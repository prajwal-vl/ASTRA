import { fmt } from "../../components/ui";
import { usePoll } from "../../hooks/useChannel";
import { api } from "../../services/api";
import { downloadJson } from "../../services/landerImport";
import type { PresetSummary, SessionConfig } from "../../services/presets";
import { StatCards } from "./LandingHistory";

const SENSOR: Record<string, string> = { altimeter: "Radar", altimeter_laser: "Laser", position: "TRN position", velocimeter: "Velocimeter", velocity_camera: "Speed camera", imu_accel: "IMU" };
const FUEL_TARGET_KG = 25;       // ASTRA's demo target, not a limit for every lander
const NOTICE = "This is the result of one ASTRA simulation run. It isn't a certification or proof of real-world safety.";

/** Shown over the 3D view the moment a landing finishes: this landing's result, the running success /
 *  accuracy / precision over all recorded landings, and the next actions. */
export default function LandingResultCard({ live, onReplay, onHistory, onClose }: { live: any; onReplay: () => void; onHistory: () => void; onClose: () => void }) {
  const r = live?.result || {};
  const td = r.touchdown || {};
  // the run is persisted a moment after touchdown; poll until the database has it (replay + report need it)
  const info = usePoll(() => api.get("/api/touchdown/telemetry").then((t) => ({ db: t.db_run_id, perr: t.persist_error })), 1500, [live?.run_uid]);
  const stored = !!info.data?.db;
  const hist = usePoll(() => (stored ? api.get(`/api/touchdown/history?limit=500&controller=${r.controller}`) : Promise.resolve(null)), 0, [stored, live?.run_uid]);
  const ok = !!r.success;
  const checks = td.checks ? Object.entries(td.checks) : [];
  const faults: [string, any][] = Object.entries(r.sensor_faults || {});
  // use the starting settings only if they belong to this run
  const cfg = usePoll(() => api.get<SessionConfig>("/api/touchdown/config"), 0, [live?.run_uid]);
  const start = cfg.data && cfg.data.run_uid === live?.run_uid ? cfg.data : null;
  const presets = usePoll(() => api.get<PresetSummary[]>("/api/presets?module=touchdown"), 0, [live?.run_uid]);
  const preset = start?.preset ? presets.data?.find((p) => p.id === start.preset) : null;
  const unchecked = !!preset?.custom;
  const vehicle = !start ? "Vehicle unknown" : start.preset ? preset?.name ?? start.preset : "Custom setup";
  const sensor = start?.resolved?.lidar?.sensor;
  const aborted = !!td.aborted || (r.phase_history || []).some((h: any) => h.to === "ABORT");
  const lowFuel = typeof r.fuel_remaining_kg === "number" && r.fuel_remaining_kg < FUEL_TARGET_KG;
  // SUSPECT is only a warning. A sensor counts as isolated only if its status is ISOLATED.
  const channels: Record<string, any> = live?.sensor_health?.channels || {};
  const faulty = new Set([...faults.map(([ch]) => ch), ...(r.scheduled_faults || []).filter((x: any) => x.t_on != null).map((x: any) => x.channel)]);
  const noFault = Object.keys(channels).filter((ch) => channels[ch]?.status === "ISOLATED" && !faulty.has(ch));
  const faultText = (ch: string, f: any): [boolean, string] => {
    const name = SENSOR[ch] ?? ch;
    if (f.isolated == null) return [false, `${name} drift was not isolated`];
    if (f.detection_delay_s != null && f.detection_delay_s < 0) return [false, `${name} was isolated before its drift began`];
    return [true, `${name} drift isolated${f.detection_delay_s != null ? ` after ${fmt(f.detection_delay_s, 1)} s` : ""}`];
  };
  const download = () => downloadJson(`astra_result_${live?.run_uid ?? "run"}.json`, {
    format: "astra-result-1", notice: NOTICE, run_uid: live?.run_uid ?? null,
    vehicle: { id: start?.preset ?? null, name: vehicle, unchecked: start ? unchecked : null },
    result: r, starting_settings: start?.resolved ?? null,
    sensor_status: Object.fromEntries(Object.entries(channels).map(([ch, v]) => [ch, v?.status ?? null])),
  });
  return (
    <div className="absolute inset-0 z-20 grid place-items-center p-4" style={{ background: "rgba(8,10,16,.45)" }}>
      <div className="panel w-full max-w-[760px] p-5 max-h-full overflow-y-auto scroll-thin">
        <div className="flex items-start justify-between gap-3">
          <div><div className="eyebrow">Landing complete · {String(r.controller ?? "").toUpperCase()} · t = {fmt(r.mission_time_s, 1)} s</div>
            <h3 className={`h-display text-[28px] mt-1 ${ok ? "text-ink" : "text-danger"}`}>{ok ? "Landed safely" : r.outcome === "crash" ? "Touchdown limits violated" : `Outcome: ${r.outcome}`}</h3>
            <div className="text-[12px] text-ink2 mt-1">{vehicle} · seed {r.seed ?? "unknown"}{sensor ? ` · ${sensor === "camera" ? "camera" : "LiDAR"}` : ""}</div>
            {unchecked && <div className="text-[12px] text-warning font-semibold">Unchecked vehicle: its values haven't been compared with real hardware.</div>}</div>
          <button className="btn btn-ghost !py-1.5" onClick={onClose} aria-label="Close the result">Close</button>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-4">
          {[["Accuracy (this landing)", `${fmt(r.landing_error_m, 2)} m`, "distance from the final pad"],
            ["Touchdown speed", `${fmt(Math.abs(td.vertical_speed ?? NaN), 2)} m/s`, `horizontal ${fmt(td.horizontal_speed, 2)} m/s`],
            ["Diversions", String(r.diversions ?? 0), r.diversions ? `${fmt(r.distance_from_original_target_m, 0)} m from the original pad` : "landed on the planned pad"],
            ["Fuel used", `${fmt(r.fuel_used_kg, 0)} kg`, `${fmt(r.fuel_remaining_kg, 0)} kg left`]].map(([l, v, s]) => (
            <div key={l} className="rounded-[14px] border p-3" style={{ background: "var(--ivory)" }}><div className="eyebrow !text-[9.5px]">{l}</div>
              <div className="num text-[20px] text-ink mt-0.5">{v}</div><div className="text-[10.5px] text-muted">{s}</div></div>))}
        </div>
        {checks.length > 0 && <div className="flex flex-wrap gap-1.5 mt-3">{checks.map(([k, v]: any) => <span key={k} className={`chip ${v ? "" : "!text-white !bg-[var(--danger)]"}`}>{k.replace(/_ok$/, "").replace(/_/g, " ")}{v ? "" : ": failed"}</span>)}
          {(r.hover_scans || []).length > 0 && <span className="chip">hover-scan ×{r.hover_scans.length}</span>}
        </div>}
        {(aborted || lowFuel || noFault.length > 0 || faults.length > 0) && <ul className="mt-3 text-[12px] space-y-1" role="status">
          {aborted && <li className="text-danger">The mission used an emergency ABORT{ok ? ", then landed." : "."}</li>}
          {lowFuel && <li className="text-warning">{fmt(r.fuel_remaining_kg, 1)} kg of fuel left: below ASTRA's {FUEL_TARGET_KG} kg demo target (not a limit for every lander).</li>}
          {faults.map(([ch, f]) => { const [good, text] = faultText(ch, f); return <li key={ch} className={good ? "text-ink2" : "text-danger"}>{text}</li>; })}
          {noFault.map((ch) => <li key={ch} className="text-danger">{SENSOR[ch] ?? ch} was isolated, but no fault was recorded for it.</li>)}
        </ul>}
        <p className="text-[11px] text-muted mt-3">{NOTICE}</p>
        <div className="mt-5"><div className="eyebrow mb-2">All recorded {String(r.controller ?? "").toUpperCase()} landings</div>
          {hist.data ? <StatCards s={hist.data.stats} /> : <div className="text-[12px] text-muted">{info.data?.perr ? `Not stored: ${info.data.perr}` : "Saving this landing to the database…"}</div>}</div>
        <div className="flex flex-wrap gap-2 mt-5">
          <button className="btn btn-primary" disabled={!stored} onClick={onReplay}>Play back this landing</button>
          <button className="btn btn-ghost" onClick={onHistory}>History</button>
          <a className={`btn btn-ghost ${stored ? "" : "pointer-events-none opacity-40"}`} href={api.url(`/api/runs/${live?.run_uid}/report.pdf`)} target="_blank" rel="noreferrer">Download the report (PDF)</a>
          <button className="btn btn-ghost" disabled={!cfg.data && !cfg.error} onClick={download}>Download the result data (JSON)</button>
          <button className="btn btn-ghost ml-auto" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}
