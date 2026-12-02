import { useEffect, useState } from "react";
import { usePoll } from "../hooks/useChannel";
import { api } from "../services/api";
import { downloadJson } from "../services/landerImport";
import { ErrorNote, Field, fmt } from "./ui";

interface Summary { missions: number; landed: number; aborts: number; errors: number; fuel_kg: number | null; error_m: number | null; worst_limit_use: number | null; least_fuel_kg: number | null }
interface Job {
  id: string; preset: string; name: string; unchecked: boolean; created: number; done: number; total: number; stage?: "search" | "check";
  status: "starting" | "running" | "completed" | "failed" | "interrupted"; error?: string | null; notice?: string; accepted?: boolean;
  reasons?: string[]; start?: Record<string, number>; proposal?: Record<string, number>;
  search?: { tried: number }; check?: { original: Summary; best: Summary };
}
const NAMES: Record<string, string> = {
  profile_accel: "Planned braking [m/s²]", profile_k_low: "Final descent speed for each metre of height [1/s]", side_kp: "Sideways control (P)",
  side_ki: "Sideways control (I)", down_kp: "Vertical control (P)", down_ki: "Vertical control (I)", attitude_wn: "Turning speed [rad/s]",
};

/** Searches for better flight settings, then tests them on different missions. Only settings that pass can be saved. */
export default function TuningCard({ presetId, disabled, onSaved }: { presetId: string; disabled: boolean; onSaved: (id: string) => void }) {
  const [active, setActive] = useState(false);
  const [working, setWorking] = useState(false);
  const [id, setId] = useState(`${presetId.slice(0, 34)}_tuned`);
  const [saved, setSaved] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const latest = usePoll(() => api.get<Job | null>(`/api/tuning/latest?preset=${encodeURIComponent(presetId)}`), active ? 2000 : 0, [presetId, active]);
  const job = latest.data?.preset === presetId ? latest.data : null;
  const running = job?.status === "starting" || job?.status === "running";
  useEffect(() => { setActive(running); }, [running]);
  const act = async (f: () => Promise<unknown>) => {
    setWorking(true); setErr(null);
    try { await f(); latest.refresh(); } catch (e: any) { setErr(e.message); } finally { setWorking(false); }
  };
  const save = () => act(async () => {
    const p = await api.post<{ id: string }>(`/api/tuning/${job!.id}/save`, { id, name: `${job!.name} (tuned)`.slice(0, 80) });
    setSaved(p.id); onSaved(p.id);
  });
  const row = (label: string, f: (s: Summary) => string) => job?.check && (
    <tr><td className="pr-3">{label}</td><td className="pr-3 num">{f(job.check.original)}</td><td className="num">{f(job.check.best)}</td></tr>);

  return (
    <details className="rounded-[12px] border px-3 py-2.5 text-[13px] text-ink2">
      <summary className="cursor-pointer font-semibold text-ink">Automatic tuning</summary>
      <p className="mt-2">Looks for better <b>flight settings</b> for the saved vehicle, using PID and its own hazard sensor. Then it tests the best ones on <b>different missions</b>, including a late hazard and sensor faults. It never changes the vehicle, safety limits, site checks or hovers. This takes several minutes and uses several CPU cores, so don't run it during a live demo.</p>
      <div className="flex gap-2 mt-2">
        {running ? <button className="btn btn-ghost" disabled={working} onClick={() => act(() => api.post(`/api/tuning/${job!.id}/stop`))}>Stop</button>
          : <button className="btn btn-sage" disabled={working || disabled} onClick={() => { setSaved(null); void act(() => api.post("/api/tuning", { preset: presetId })); }}>Start tuning</button>}
      </div>
      <ErrorNote error={err || latest.error} />
      {job && <div className="mt-3" role="status">
        <div className="font-semibold text-ink">{job.name}{job.unchecked ? " · ! UNCHECKED vehicle" : ""} · {new Date(job.created * 1000).toLocaleString()}</div>
        {running && <div>{job.stage === "check" ? "Step 2 of 2: testing the best settings on different missions" : "Step 1 of 2: looking for better settings"}: {job.done}{job.total ? ` of up to ${job.total}` : ""} missions finished</div>}
        {(job.status === "failed" || job.status === "interrupted") && <div className="text-danger">{job.status === "failed" ? `Tuning failed: ${job.error ?? "unknown error"}` : "Tuning was stopped early, so there's no result."}</div>}
        {job.status === "completed" && <div className={job.accepted ? "font-semibold" : "font-semibold text-warning"}>
          {job.accepted ? "These settings passed every check and can be saved as a new vehicle." : "No new settings are offered. Keep the original settings."}</div>}
        {!!job.reasons?.length && <ul className="list-disc pl-4 mt-1">{job.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
        {job.check && <div className="overflow-x-auto mt-2"><table><thead><tr className="text-left"><th className="pr-3">Different missions</th><th className="pr-3">Original</th><th>New</th></tr></thead><tbody>
          {row("Landed", (s) => `${s.landed} of ${s.missions}`)}{row("Used ABORT", (s) => `${s.aborts}`)}
          {row("Average fuel left [kg]", (s) => fmt(s.fuel_kg, 1))}{row("Least fuel left [kg]", (s) => fmt(s.least_fuel_kg, 1))}
          {row("Average landing error [m]", (s) => fmt(s.error_m, 2))}{row("Most of any landing limit used [%]", (s) => (s.worst_limit_use === null ? "—" : fmt(s.worst_limit_use * 100, 0)))}
        </tbody></table></div>}
        {job.check && job.proposal && <details className="mt-2"><summary className="cursor-pointer">Settings (original → new)</summary>
          <ul className="list-disc pl-4 mt-1">{Object.entries(job.proposal).map(([k, v]) => <li key={k}>{NAMES[k] ?? k}: {job.start?.[k]} → <b>{v}</b></li>)}</ul></details>}
        {job.notice && <p className="mt-2 text-muted">{job.notice}</p>}
        {job.accepted && !saved && <div className="flex flex-wrap items-end gap-2 mt-2">
          <Field label="New vehicle id"><input className="input num" maxLength={40} value={id} onChange={(e) => setId(e.target.value)} /></Field>
          <button className="btn btn-sage" disabled={working || disabled} onClick={save}>Save as a new vehicle</button></div>}
        {saved && <p className="mt-2">Saved as <b>{saved}</b>. Choose it from the vehicle list to use it.</p>}
        {job.status === "completed" && <button className="btn btn-ghost !py-1.5 mt-2" onClick={() => downloadJson(`astra_tuning_${job.preset}.json`, job)}>Download the full tuning result (JSON)</button>}
      </div>}
    </details>
  );
}
