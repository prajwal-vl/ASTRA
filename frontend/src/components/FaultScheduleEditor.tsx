import { useState } from "react";
import { usePoll } from "../hooks/useChannel";
import { api } from "../services/api";
import { ErrorNote, Field, fmt, Panel } from "./ui";

const NAMES: Record<string, string> = { altimeter: "Radar altimeter", altimeter_laser: "Laser altimeter", position: "TRN position", velocimeter: "Doppler velocimeter", velocity_camera: "Speed camera (sideways)" };
const DEFAULT_VALUE: Record<string, string> = { drift: "0.5", degradation: "3", dropout: "0" };

/** Add sensor faults before a run. They belong to this run only, so a reset clears them. */
export default function FaultScheduleEditor({ snap }: { snap: any }) {
  const channels = Object.keys(snap?.sensor_health?.channels || {});
  const [form, setForm] = useState({ channel: "altimeter", kind: "drift", trigger: "time", at: "20", value: "0.5", duration: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const schedule = usePoll(() => api.get<any[]>("/api/touchdown/faults/schedule"), 2000, [snap?.run_uid]);
  const channel = channels.includes(form.channel) ? form.channel : channels[0];
  const ready = snap?.status === "idle" && !!channel;
  const planned = new Set((schedule.data || []).filter((f) => f.state !== "cleared").map((f) => f.channel));
  const faulty = new Set([...planned, channel]);
  const bank = !!snap?.sensor_health?.bank;          // fault-tolerant navigation
  const risky = bank ? null : faulty.has("velocimeter") ? "velocimeter" : faulty.size > 1 ? "several" : null;
  const noSideways = bank && faulty.has("velocimeter") && faulty.has("position") && (!channels.includes("velocity_camera") || faulty.has("velocity_camera"));
  const tooEarly = bank && form.trigger === "time" && Number(form.at) < 10;
  const set = (p: Partial<typeof form>) => setForm((x) => ({ ...x, ...p }));

  const add = async () => {
    setError(null);
    const at = Number(form.at), value = Number(form.value);
    const duration = form.duration.trim() === "" ? null : Number(form.duration);
    if (form.at.trim() === "" || !Number.isFinite(at) || at < 0) { setError("Enter a start time or height of 0 or more."); return; }
    if (form.kind !== "dropout" && (form.value.trim() === "" || !Number.isFinite(value))) { setError("Enter a number for the fault strength."); return; }
    if (form.kind === "drift" && value === 0) { setError("The drift rate can't be 0."); return; }
    if (form.kind === "degradation" && value < 1) { setError("The noise multiplier must be 1 or more."); return; }
    if (duration !== null && (!Number.isFinite(duration) || duration <= 0)) { setError("The length must be more than 0, or blank to keep the fault on."); return; }
    setBusy(true);
    try {
      await api.post("/api/touchdown/faults/schedule", { channel, kind: form.kind, trigger: form.trigger, at,
        value: form.kind === "dropout" ? 0 : value, duration });
      schedule.refresh();
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  };

  const text = (key: "at" | "value" | "duration") => <input className="input num" type="number" step="any" value={form[key]} onChange={(e) => set({ [key]: e.target.value })} />;
  return (
    <Panel eyebrow="Before the run" title="Fault schedule" className="mt-4">
      <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
        <Field label="Sensor"><select className="select" value={channel ?? ""} onChange={(e) => set({ channel: e.target.value })}>
          {channels.map((c) => <option key={c} value={c}>{NAMES[c] ?? c}</option>)}</select></Field>
        <Field label="Fault"><select className="select" value={form.kind} onChange={(e) => set({ kind: e.target.value, value: DEFAULT_VALUE[e.target.value] })}>
          <option value="drift">Slow drift</option><option value="dropout">No readings</option><option value="degradation">More noise</option></select></Field>
        {form.kind !== "dropout" && <Field label={form.kind === "drift" ? "Drift rate (units per second)" : "Noise multiplier"}>{text("value")}</Field>}
        <Field label="Start by"><select className="select" value={form.trigger} onChange={(e) => set({ trigger: e.target.value })}>
          <option value="time">Time</option><option value="agl">Height above ground</option></select></Field>
        <Field label={form.trigger === "time" ? "Start time [s]" : "Start height [m]"}>{text("at")}</Field>
        <Field label="Length [s], blank = stays on">{text("duration")}</Field>
      </div>
      {risky && <p className="text-[12px] text-warning mt-3" role="status"><b>Not safe yet:</b> {risky === "velocimeter"
        ? "with a velocimeter fault, ASTRA can isolate working sensors or crash."
        : "with faults in more than one sensor, ASTRA can isolate the wrong sensor or crash."} Use this for testing, not your main demo.</p>}
      {noSideways && <p className="text-[12px] text-warning mt-3" role="status"><b>This can crash:</b> no other sensor measures sideways movement, so ASTRA can't replace the missing information.</p>}
      {tooEarly && <p className="text-[12px] text-warning mt-3" role="status"><b>Too early:</b> ASTRA assumes its sensors are working for the first 10 s, so it may not find this fault.</p>}
      <button className="btn btn-sage mt-3" disabled={!ready || busy} onClick={add}>Add fault</button>
      <p className="text-[11.5px] text-muted mt-2">{ready ? "Faults are only for this run. Reset or starting a new run clears them."
        : "Click Reset to set up faults for a new run."} Don't add another fault to the same sensor during the run.</p>
      <ErrorNote error={error} />
      {(schedule.data || []).length > 0 && <ul className="mt-3 text-[12px] text-ink2 space-y-1">{(schedule.data || []).map((f, i) => <li key={i}>
        <b>{NAMES[f.channel] ?? f.channel}</b>: {f.kind}{f.kind !== "dropout" ? ` (${fmt(f.value, 2)})` : ""}, {f.trigger === "time" ? `at ${fmt(f.at, 1)} s` : `below ${fmt(f.at, 0)} m`}
        {f.duration ? `, for ${fmt(f.duration, 1)} s` : ", stays on"} · {f.state}</li>)}</ul>}
    </Panel>
  );
}
